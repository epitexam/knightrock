"""Dash and footstep frame ladders, extracted from ``particle_frames.py``."""

from __future__ import annotations

import pygame

from src.presentation.fx.draw import shape_shaded
from src.presentation.fx.particle_frames import (
    _dash_bucket,
    _dash_cache,
    _dash_motes,
    _shade,
    _sheet_shape,
    _span,
)
from src.shared.colors import FXColors
from src.simulation.fx_tuning import DashDust, FootstepDust


def _dash_step(radius: float, step: int, tint: float, variant: int) -> pygame.Surface:
    """One step of the trail: the sheet at its size for this step.

    The landing sheet's step with the dark side dropped: no rim and no
    shadow, so it carries the lit edge and the body and nothing else. The block
    gave its rim up for the same reason and the landing sheet's argument
    applies unchanged -- the trail hangs on open air, where an outline is a
    grey edge drawn around a light mark, and where a shadow underneath a
    puff-less mark is a shape floating over nothing.

    What is left is the arrangement that does the work: many small lobes rather
    than a few large ones, so the silhouette is notched, and a one-pixel lit
    edge along the top of all of them rather than a disc of light inside one.
    """
    opened = 1.0 + DashDust.GROWTH * step
    reach = radius * opened
    squash = 1.0 - (1.0 - DashDust.SQUASH) * max(0.0, 1.0 - step)
    motes = _dash_motes(variant)
    half_w, half_h = _span(motes, reach, squash)
    surface = pygame.Surface((2 * half_w, 2 * half_h), pygame.SRCALPHA)
    shape_shaded(
        surface,
        (half_w, half_h),
        _sheet_shape(motes, reach, squash),
        _shade(FXColors.dust, tint),
        _shade(FXColors.dust_lit, tint),
    )
    return surface


def dash_tint(index: int, count: int) -> float:
    """The body tone the trail puff at ``index`` of ``count`` is drawn in.

    Spread across ``DashDust.TINT`` by the emission's own length rather than
    against a fixed palette. The burst and the ticks are different lengths, so
    a fixed row would draw a two-puff tick as two adjacent tones -- two
    near-identical clouds -- and leave the top of the range unused on the
    burst that is the one mark the whole dash is read from.
    """
    low, high = DashDust.TINT
    if count < 2:
        return low
    return low + (high - low) * index / (count - 1)


def footstep_tint(index: int, foot: bool) -> float:
    """The body tone for one half of one footstep.

    Discrete, drawn from :func:`_footstep_tints`, because the ladder is keyed on
    the tone it is handed, rounded to three places, so a *continuously* sampled
    tone misses the cache on every spawn and paints four surfaces to replace one.
    See ``FootstepDust.TONES`` for what that cost before it was fixed.

    Indexed by the within-step slot *and* by which foot laid it, which is what
    keeps a comb from being a row of identical marks. ``index`` alone would hand
    every step in the game the same two tones -- the same pair repeated for as
    long as the player holds a direction -- and the foot alternates for free,
    since the emitter is already carrying which one this is. Two feet against
    four tones is two pairs, swapping as the steps alternate.
    """
    tones = _footstep_tints()
    offset = 0 if foot else len(tones) // 2
    return tones[(index + offset) % len(tones)]


def _footstep_tints() -> tuple[float, ...]:
    """The body shifts a footstep is drawn from, across ``FootstepDust.TINT``.

    The landing fan's own builder, for the same reason it is discrete: a tone
    costs a cached row instead of a surface per particle.

    Built per call rather than memoized, which is what its two neighbours do and
    what the saving is worth: this is four pieces of arithmetic, twenty times a
    second, and a memo over it measured at nineteen microseconds per second --
    nothing against the ladder it exists to feed. It would also have been the
    only mutable piece of module state in the file, and a stale one would
    quietly ignore a changed ``FootstepDust.TINT``.
    """
    low, high = FootstepDust.TINT
    count = max(1, FootstepDust.TONES)
    if count < 2:
        return (low,)
    span = high - low
    return tuple(low + span * i / (count - 1) for i in range(count))


def dash_variant(index: int, count: int) -> int:
    """The silhouette the trail puff at ``index`` of ``count`` is drawn from.

    A stride, not an offset like the landing fan's, and the difference is
    deliberate. A dash's ticks are laid one after another along the same 88px
    of path, and the ribbon is one continuous mark: two ticks drawn from
    different silhouettes read as two separate events on one movement. Every
    member of an emission takes its variant from the same head of the palette,
    so a tick and a burst agree on shape even though they differ in size.
    """
    return index % max(1, DashDust.VARIANTS)


def dash_frames(radius: float, tint: float = 0.0, variant: int = 0) -> list[pygame.Surface]:
    """The shared billow of every trail puff of about ``radius``, in one tone.

    The landing ladder's contract, and the reason for it applies twice over
    here. A dash lays puffs on a cadence rather than in a single fan, so there
    are more of them alive at once, and a continuous radius would mean a
    surface per particle -- exactly the allocation that is the plane's main
    remaining cost. Keyed on the discrete radii in
    ``DashDust.BUCKETS``, the discrete tones in ``DashDust.TINT`` and the
    discrete silhouettes in ``DashDust.VARIANTS``, and built once per session.

    A display format change invalidates the cache along with everything else.
    """
    key = (_dash_bucket(radius), round(tint, 3), variant % max(1, DashDust.VARIANTS))
    cached = _dash_cache.get(key)
    if cached is not None:
        return cached
    ladder = [_dash_step(key[0], step, tint, key[2]) for step in range(DashDust.STEPS)]
    _dash_cache[key] = ladder
    return ladder
