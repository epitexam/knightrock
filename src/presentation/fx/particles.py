"""The particles themselves: what each one looks like and how it moves.

A particle subclasses :class:`FxParticle`, declares its physics as class
attributes, and paints its pixels once in ``_paint``. Nothing in here knows
about the plane it lands in, the entity that caused it, or the budget that
paid for it -- that is the spawners' half, and keeping the split sharp is
what makes each half testable on its own.

The two rules that decide whether a shape reads as pixel art are implemented
in :mod:`src.presentation.fx.draw` and every particle here rests on them: whole
pixels, dark ink rims, and alpha in discrete steps.
"""

from __future__ import annotations

from src.presentation.fx import arc_particles, particle_frames
from src.presentation.fx.arc_particles import (
    CorpseParticle as CorpseParticle,
)
from src.presentation.fx.arc_particles import (
    DizzyVortexParticle as DizzyVortexParticle,
)
from src.presentation.fx.arc_particles import (
    ImpactDecalParticle as ImpactDecalParticle,
)
from src.presentation.fx.arc_particles import (
    OrbitParticle as OrbitParticle,
)
from src.presentation.fx.arc_particles import (
    ShatterArcParticle as ShatterArcParticle,
)
from src.presentation.fx.arc_particles import (
    ShieldArcParticle as ShieldArcParticle,
)
from src.presentation.fx.arc_particles import (
    SweatParticle as SweatParticle,
)
from src.presentation.fx.dash_frames import (
    _dash_step as _dash_step,
)
from src.presentation.fx.dash_frames import (
    dash_frames as dash_frames,
)
from src.presentation.fx.dash_frames import (
    dash_tint as dash_tint,
)
from src.presentation.fx.dash_frames import (
    dash_variant as dash_variant,
)
from src.presentation.fx.dash_frames import (
    footstep_tint as footstep_tint,
)
from src.presentation.fx.dust_particles import (
    DashDustParticle as DashDustParticle,
)
from src.presentation.fx.dust_particles import (
    DustParticle as DustParticle,
)
from src.presentation.fx.dust_particles import (
    FootstepDustParticle as FootstepDustParticle,
)
from src.presentation.fx.dust_particles import (
    GrainParticle as GrainParticle,
)
from src.presentation.fx.frames import (
    _shard_cache as _shard_cache,
)
from src.presentation.fx.frames import (
    shard_frames as shard_frames,
)
from src.presentation.fx.particle_base import FxParticle as FxParticle
from src.presentation.fx.particle_frames import (
    _DASH_MOTES as _DASH_MOTES,
)
from src.presentation.fx.particle_frames import (
    _GRAIN_SURFACES as _GRAIN_SURFACES,
)
from src.presentation.fx.particle_frames import (
    _PUFF_MOTES as _PUFF_MOTES,
)
from src.presentation.fx.particle_frames import (
    _SHEET_SEED as _SHEET_SEED,
)
from src.presentation.fx.particle_frames import (
    _dash_bucket as _dash_bucket,
)
from src.presentation.fx.particle_frames import (
    _dash_cache as _dash_cache,
)
from src.presentation.fx.particle_frames import (
    _dash_motes as _dash_motes,
)
from src.presentation.fx.particle_frames import (
    _grain_surface as _grain_surface,
)
from src.presentation.fx.particle_frames import (
    _mote_band as _mote_band,
)
from src.presentation.fx.particle_frames import (
    _nearest_bucket as _nearest_bucket,
)
from src.presentation.fx.particle_frames import (
    _puff_bucket as _puff_bucket,
)
from src.presentation.fx.particle_frames import (
    _puff_cache as _puff_cache,
)
from src.presentation.fx.particle_frames import (
    _puff_motes as _puff_motes,
)
from src.presentation.fx.particle_frames import (
    _puff_step as _puff_step,
)
from src.presentation.fx.particle_frames import (
    _puff_tints as _puff_tints,
)
from src.presentation.fx.particle_frames import (
    _shade as _shade,
)
from src.presentation.fx.particle_frames import (
    _sheet_shape as _sheet_shape,
)
from src.presentation.fx.particle_frames import (
    _span as _span,
)
from src.presentation.fx.particle_frames import (
    _vortex_cache as _vortex_cache,
)
from src.presentation.fx.particle_frames import (
    puff_frames as puff_frames,
)
from src.presentation.fx.particle_frames import (
    puff_tint as puff_tint,
)
from src.presentation.fx.particle_frames import (
    puff_variant as puff_variant,
)
from src.presentation.fx.particle_frames import (
    vortex_frames as vortex_frames,
)


def clear_frame_cache() -> None:
    """Drop every cached particle surface (display format changed)."""
    particle_frames.clear_frame_cache()
    arc_particles.clear_shield_cache()
