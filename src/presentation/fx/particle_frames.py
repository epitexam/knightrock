"""Frame ladders and cached surfaces for the particle families.

Extracted from ``particles.py``: building pixels is independent of the particle
classes that move them. The public names are re-exported by ``particles.py``.
"""

from __future__ import annotations

import math
import random

import pygame

from src.presentation.fx.draw import (
    Shape,
    ShapeAt,
    inked_polygon,
    mote_shape,
    shape_shaded,
    snap,
    speck,
    streak_points,
)
from src.presentation.fx.frames import _shard_cache as _shard_cache
from src.presentation.fx.frames import shard_frames as shard_frames
from src.shared.colors import Color, FXColors
from src.simulation.fx_tuning import DashDust, Dust, FxDizzy


def _shade(color: Color, amount: float) -> Color:
    """``color`` lifted toward white by ``amount``, for per-particle variety."""
    lift = min(1.0, max(0.0, amount))
    if lift <= 0.0:
        return color
    return (
        min(255, snap(color[0] + (255 - color[0]) * lift)),
        min(255, snap(color[1] + (255 - color[1]) * lift)),
        min(255, snap(color[2] + (255 - color[2]) * lift)),
    )


_GRAIN_SURFACES: dict[tuple[int, float], pygame.Surface] = {}


def _grain_surface(size: int, tint: float) -> pygame.Surface:
    """One speck, on a surface cut exactly to it.

    No ink and no rim, on two counts. A rim around a two-pixel square is three
    pixels of edge and one of mass, so the mark becomes the outline rather than
    the dust; and the grains are the shadowed debris a kick scatters, so they
    are drawn off ``dust_grain`` and never lifted above the sheet's own body
    tone -- a field of highlights is glitter, and glitter is what a parry is
    for.
    """
    side = max(1, int(size))
    key = (side, round(tint, 3))
    cached = _GRAIN_SURFACES.get(key)
    if cached is not None:
        return cached
    surface = pygame.Surface((side, side), pygame.SRCALPHA)
    speck(surface, _shade(FXColors.dust_grain, tint), (side // 2, side // 2), side)
    _GRAIN_SURFACES[key] = surface
    return surface


_SHEET_SEED = 0x5EED
"""The seed the mote layouts are drawn from.

Its own constant rather than the FX stream's: these layouts are shapes, and
the ladder hands the same one to every puff of a size for the whole session.
Drawing them from a live stream would make a fan's members differ between two
landings, which the eye reads as the game shaking.
"""


_puff_cache: dict[tuple[int, float, int], list[pygame.Surface]] = {}
_dash_cache: dict[tuple[int, float, int], list[pygame.Surface]] = {}

_vortex_cache: list[pygame.Surface] = []
_PUFF_MOTES: dict[int, Motes] = {}
_DASH_MOTES: dict[int, Motes] = {}
"""The lobe layouts, memoized per variant.

A layout is a fixed list of shares, so there is one per variant and never more
-- where the old ladder held a list of four large discs written out in
settings, and every size bucket re-expressed it.
"""


def _nearest_bucket(radius: float, buckets: tuple[int, ...]) -> int:
    """The entry of ``buckets`` whose radius is closest to ``radius``.

    Nearest rather than rounded down, and never below the table's floor: a
    puff asked for at less than the smallest still gets the smallest, so a
    ladder has one row per bucket rather than growing a new one per radius
    anyone asked for.
    """
    reach = max(0.0, float(radius))
    return min(buckets, key=lambda bucket: abs(bucket - reach))


def _puff_bucket(radius: float) -> int:
    """The landing ladder entry whose radius a puff of ``radius`` should use."""
    return _nearest_bucket(radius, Dust.PUFF_BUCKETS)


def _dash_bucket(radius: float) -> int:
    """The trail ladder entry whose radius a puff of ``radius`` should use."""
    return _nearest_bucket(radius, DashDust.BUCKETS)


def _puff_step(radius: float, step: int, tint: float, variant: int) -> pygame.Surface:
    """One step of the sheet: the cloud at its size for this step.

    Drawn at the radius it has *become* rather than the one it started at, so
    the ladder is the growth. The first step is flattened because that is the
    shape dust has while it is still leaving the floor, and the flatten relaxes
    to nothing over the ladder.
    """
    opened = 1.0 + Dust.PUFF_GROWTH * step
    reach = radius * opened
    squash = 1.0 - (1.0 - Dust.PUFF_SQUASH) * max(0.0, 1.0 - step)
    motes = _puff_motes(variant)
    half_w, half_h = _span(motes, reach, squash)
    surface = pygame.Surface((2 * half_w, 2 * half_h), pygame.SRCALPHA)
    shape_shaded(
        surface,
        (half_w, half_h),
        _sheet_shape(motes, reach, squash),
        _shade(FXColors.dust, tint),
        _shade(FXColors.dust_lit, tint),
        _shade(FXColors.dust_deep, tint),
        _shade(FXColors.dust_shade, tint),
    )
    return surface


def _puff_motes(variant: int) -> Motes:
    """The landing sheet's lobe layout, as shares of a unit radius.

    Cached per variant, because it is the same list scaled once per step of
    every ladder that uses it, and a layout built from a fresh draw each time
    would make two puffs of one size and one tone differ for no reason.

    Seeded off the variant rather than off the FX stream on purpose: this is
    a shape, and a shape that changed between two landings would read as the
    game jittering. The variant is the only thing allowed to change it, and it
    is an index off the fan.
    """
    cached = _PUFF_MOTES.get(variant)
    if cached is None:
        cached = _mote_band(
            Dust.PUFF_MOTES,
            Dust.PUFF_BASE_SHARE,
            Dust.PUFF_TOP_SHARE,
            Dust.PUFF_MOTE_EVERY,
            Dust.PUFF_MOTE_SPREAD,
            Dust.PUFF_MOTE_RISE,
            Dust.PUFF_MOTE_BASELINE,
            Dust.PUFF_CHIP_SHARE,
            Dust.PUFF_CHIP_SIDES,
            Dust.PUFF_CHIP_TURN,
            Dust.PUFF_CHIP_GROW,
            variant,
        )
        _PUFF_MOTES[variant] = cached
    return cached


def _dash_motes(variant: int) -> Motes:
    """The trail sheet's lobe layout, as shares of a unit radius."""
    cached = _DASH_MOTES.get(variant)
    if cached is None:
        cached = _mote_band(
            DashDust.MOTES,
            DashDust.BASE_SHARE,
            DashDust.TOP_SHARE,
            DashDust.MOTE_EVERY,
            DashDust.MOTE_SPREAD,
            DashDust.MOTE_RISE,
            DashDust.MOTE_BASELINE,
            DashDust.CHIP_SHARE,
            DashDust.CHIP_SIDES,
            DashDust.CHIP_TURN,
            DashDust.CHIP_GROW,
            variant,
        )
        _DASH_MOTES[variant] = cached
    return cached


def _mote_band(
    count: int,
    base_share: tuple[float, float],
    top_share: tuple[float, float],
    every: int,
    spread: float,
    rise: tuple[float, float],
    baseline: float,
    chip_share: float,
    chip_sides: tuple[int, int],
    chip_turn: float,
    chip_grow: float,
    variant: int,
) -> Motes:
    """The sheet's parts, as shares of a unit radius, split by kind.

    Returns discs and chips separately because the caller unions them into one
    shape -- :func:`mote_shape` takes both lists, and the two kinds only differ
    in how their outline is built, not in where they sit or how big they are.

    Two strata, and the split between them is the whole *mass*. The *base* is
    the lower band: large, close together, and drawn low enough to touch, so it
    merges into one connected form. The *fringe* sits above it: smaller, and
    spread across a range of heights wider than a lobe is tall, so it overlaps
    the base in places and stands clear of it in others. That alternation is
    the notch, and the notch is what stops the silhouette being one smooth
    convex outline -- which is all four of the large discs the puff used to be
    ever summed up to, whatever the discs were offset by.

    Drawing both strata from one distribution fails, and not subtly. The height
    spread that gives the top its notches is the same spread that pulls the
    bottom lobes out of each other's reach, and the sheet comes out as a row of
    separate puffs hanging in the air. So the base is given its own, much
    tighter, band of heights and the fringe is free to scatter.

    Which of the two kinds a lobe is drawn as is the ``chip_share`` draw, and
    it is the difference between a heap of beads and a heap of gravel. There is
    no pattern in it -- an every-``n`` stride was tried and reads as corduroy
    along the bottom -- so it comes off the stream, seeded by the variant like
    everything else in the layout.

    A chip is then drawn ``chip_grow`` times larger than the disc it replaced,
    because a polygon covers less than the circle inscribed in the same radius
    and the share is drawn on the same numbers. Swapping part for part at one
    radius does not square the band, it thins it.

    Unit-radius shares, so one layout serves every size on the ladder and the
    shape scales with the puff rather than being re-drawn at each of them.
    """
    rng = random.Random(_SHEET_SEED + variant * 1021)
    base_count = max(1, count // 2 + 1)
    low, high = rise
    least, most = chip_sides
    turn = 2.0 * math.pi * max(0.0, chip_turn)
    discs: list[tuple[float, float, float]] = []
    chips: list[tuple[float, float, float, int, float]] = []
    for index in range(count):
        along = (index + 0.5) / count
        # Stratified across the band and then jittered within a slot, so the
        # sheet is always full width -- a plain draw would leave its ends thin
        # and make half the puffs in a fan smaller than the rest.
        x = spread * (2.0 * along - 1.0) + spread * rng.uniform(-0.7, 0.7) / count
        if index < base_count:
            share = rng.uniform(*base_share)
            # A lobe's own thickness, not a share of the rise band: the base
            # has to be able to touch itself at this spread, and borrowing the
            # fringe's range is the one number that stops it. It straddles the
            # band's floor rather than sitting on it, which is what notches the
            # *bottom* edge too -- the shadow pass fills the gaps between parts
            # drawn at one height, so a base band with a single height is a
            # smooth curve along the floor whichever way its top is cut.
            lift = rng.uniform(-0.07, 0.18)
        else:
            above = index - base_count
            share = top_share[1] if above % every == 0 else rng.uniform(*top_share)
            lift = rng.uniform(low, high)
        # Screen y grows downward, so a part sitting above the floor is the
        # smaller y. Hence the subtraction.
        y = baseline - lift
        if rng.random() < chip_share:
            chips.append(
                (
                    x,
                    y,
                    share * chip_grow,
                    rng.randint(least, most),
                    rng.uniform(0.0, turn),
                )
            )
        else:
            discs.append((x, y, share))
    return tuple(discs), tuple(chips)


type Motes = tuple[
    tuple[tuple[float, float, float], ...],
    tuple[tuple[float, float, float, int, float], ...],
]
"""A sheet's parts in shares of a unit radius: the discs, then the chips.

    The two kinds are kept apart because they are only different ways of
    building the same outline -- one arc by one arc, one edge by one edge --
    and nothing about where a part sits or how big it is depends on which it
    happens to be."""


_SHEET_SEED = 0x5EED
"""The seed the mote layouts are drawn from.

Its own constant rather than the FX stream's: these layouts are shapes, and
the ladder hands the same one to every puff of a size for the whole session.
Drawing them from a live stream would make a fan's members differ between two
landings, which the eye reads as the game shaking.
"""


def _sheet_shape(
    motes: Motes,
    reach: float,
    squash: float,
) -> ShapeAt:
    """The sheet's shape, rebuilt at any centre.

    The scaling happens once, here, rather than inside the four passes
    :func:`shape_shaded` makes -- so the ladder pays for it per step and not
    per pass, and so a lobe's radius and its height are multiplied by the same
    ``reach``, which is what keeps a part circular while the sheet it belongs
    to is squashed.
    """
    discs = tuple((x * reach, y * reach * squash, size * reach) for x, y, size in motes[0])
    chips = tuple(
        (x * reach, y * reach * squash, size * reach, sides, heading)
        for x, y, size, sides, heading in motes[1]
    )

    def shape_at(centre: tuple[float, float]) -> Shape:
        return mote_shape(centre, discs, chips)

    return shape_at


def _span(motes: Motes, reach: float, squash: float) -> tuple[int, int]:
    """The half-width and half-height a sheet of parts needs, as whole pixels.

    Per axis, because a sheet of dust is about twice as wide as it is tall and
    a square cut for it wastes most of what it allocates. The cut has to hold
    the widest part on each axis -- its offset plus its own radius -- and a
    spare pixel for the rim outside the silhouette and the shadow under it.

    Cutting to the nominal radius instead is what the old margins did, and they
    cut the landing puffs a surface nearly five times the size of the cloud
    drawn on it.
    """
    parts = [
        (x * reach, y * reach * squash, size * reach)
        for x, y, size in (*motes[0], *(part[:3] for part in motes[1]))
    ]
    across = snap(max((abs(x) + size for x, _, size in parts), default=1.0))
    down = snap(max((abs(y) + size for _, y, size in parts), default=1.0))
    return across + 2, down + 2


def puff_tint(index: int) -> float:
    """The body tone the puff at ``index`` in a fan is drawn in.

    Cycled rather than drawn, because the ladder is keyed on tone as well as
    radius: a fan of four sheets in four identical greys reads as a stamped
    pattern, and a row of near-identical tones is what a spot-on-the-eye
    randomiser would give. Indexed modulo the palette, so the caller can hand
    it the puff index directly.
    """
    tints = _puff_tints()
    return tints[index % len(tints)]


def puff_variant(index: int) -> int:
    """The silhouette the puff at ``index`` in a fan is drawn from.

    Offset from the tone's own palette rather than indexed alongside it, so
    that a tone and a shape can never pair up twice: with the same index for
    both, a fan of four would walk the diagonals of a four-by-four grid and
    land on ``(0,0) (1,1) (2,2) (3,3)`` -- four members matching on tone, four
    matching on shape, and a fan that looks like a diagonal.
    """
    return (index + 1) % max(1, Dust.PUFF_VARIANTS)


def _puff_tints() -> tuple[float, ...]:
    """The body shifts a fan is drawn from, evenly across ``Dust.PUFF_TINT``.

    Discrete, one per slot in ``Dust.SIZE_PROFILE``, and keyed into the ladder
    rather than blended at paint time, so a tone costs a cached row instead of
    a surface per particle.
    """
    low, high = Dust.PUFF_TINT
    count = max(1, len(Dust.SIZE_PROFILE))
    if count < 2:
        return (low,)
    span = high - low
    return tuple(low + span * index / (count - 1) for index in range(count))


def puff_frames(radius: float, tint: float = 0.0, variant: int = 0) -> list[pygame.Surface]:
    """The shared billow of every puff of about ``radius``, in one body tone.

    A puff animates by stepping a ladder rather than by redrawing its cloud,
    and the ladder is keyed on the discrete radii in ``Dust.PUFF_BUCKETS``,
    the discrete tones in ``Dust.PUFF_TINT`` and the discrete silhouettes in
    ``Dust.PUFF_VARIANTS``, built once per session. That is what makes a fan
    of four affordable: four puffs of similar size, tone and shape are
    references into the same rows, not four sets of surfaces allocated at the
    moment of landing.

    A continuous radius would mean a surface per particle, which is the
    allocation that is the FX plane's main remaining cost, and a landing is exactly when four of them happen at once.
    A display format change invalidates the cache along with everything else.
    """
    key = (_puff_bucket(radius), round(tint, 3), variant % max(1, Dust.PUFF_VARIANTS))
    cached = _puff_cache.get(key)
    if cached is not None:
        return cached
    ladder = [_puff_step(key[0], step, tint, key[2]) for step in range(Dust.PUFF_STEPS)]
    _puff_cache[key] = ladder
    return ladder


def vortex_frames() -> list[pygame.Surface]:
    """The shared rotation steps of the dizzy swirl, built once per session.

    A pinwheel of three curved arms: three of them are the only count that
    tiles a full turn without the arms touching, and the curve is what makes
    it read as a swirl rather than as three commas. Every vortex on screen
    shows the same swirl at a different step, so the steps are memoized
    rather than rebuilt per particle. A display format change invalidates
    them along with everything else.
    """
    global _vortex_cache
    if _vortex_cache:
        return _vortex_cache
    radius = FxDizzy.VORTEX_RADIUS
    side = 2 * (snap(radius) + 4)
    middle = (side / 2.0, side / 2.0)
    frames: list[pygame.Surface] = []
    for step in range(FxDizzy.VORTEX_FRAMES):
        turn = step * 2.0 * math.pi / FxDizzy.VORTEX_FRAMES
        surface = pygame.Surface((side, side), pygame.SRCALPHA)
        for arm in range(FxDizzy.VORTEX_ARMS):
            heading = turn + arm * 2.0 * math.pi / FxDizzy.VORTEX_ARMS
            short, long = FxDizzy.VORTEX_ARM_REACH
            reach = radius * (short + (long - short) * (arm % 2))
            arm_surface = inked_polygon(
                streak_points(
                    (0, 0),
                    reach,
                    FxDizzy.VORTEX_ARM_THICKNESS,
                    heading,
                    reach * FxDizzy.VORTEX_ARM_CURVE,
                ),
                FXColors.vortex,
                FXColors.vortex_ink,
                1,
                at=middle,
            )
            surface.blit(arm_surface, (0, 0))
        frames.append(surface)
    _vortex_cache = frames
    return frames


def clear_frame_cache() -> None:
    """Drop every cached frame surface (display format changed)."""
    _puff_cache.clear()
    _dash_cache.clear()
    _PUFF_MOTES.clear()
    _DASH_MOTES.clear()
    _GRAIN_SURFACES.clear()
    if isinstance(_vortex_cache, list):
        _vortex_cache.clear()
    _shard_cache.clear()
