"""Flying offensive hitbox (audit Phase 5 #3).

A projectile is a pooled sprite with its own ``hitbox`` (the offensive box),
``hurtbox`` (so it can be intercepted later), ``faction`` and lifetime. It
reuses :class:`~src.simulation.combat.hit_resolver.HitResolver` for damage so melee and
ranged hits share armor, stagger and finisher rules.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pygame
from pygame.math import Vector2
from pygame.sprite import Sprite

from src.shared.damage_types import DamageType
from src.simulation.combat.combatant_protocol import Combatant, DamageResult, Finish
from src.simulation.combat.frame_data import HitProperties
from src.simulation.combat.knockback import KnockbackConfig
from src.simulation.combat.shapes import ShapeKind, ShapePose, SweptShape
from src.simulation.combat.sweep import swept_box
from src.simulation.entities.id_factory import IdFactory, shared_id_factory

__all__ = ["FIREBOLT_CONFIG", "PIERCING_BOLT_CONFIG", "Projectile", "ProjectileConfig"]


@dataclass(frozen=True)
class ProjectileConfig:
    """Immutable projectile tuning (data-driven ready)."""

    size: tuple[float, float] = (12.0, 12.0)
    lifetime: float = 2.0
    shape: ShapeKind = ShapeKind.AABB
    angle: float = 0.0
    hit: HitProperties = field(
        default_factory=lambda: HitProperties(damage=5.0),
    )
    pierce: bool = False
    #: Downward pull in px/s², for a lobbed shot; a bolt flies straight.
    gravity: float = 0.0
    #: How it is drawn (``src/presentation/rendering/strike_trails.py``); the sprite's
    #: own image stays blank so the drawing can glow past the hitbox.
    look: str = "bolt"
    #: Loudness announced where it expires, 0 for a silent shot. A thrown stone
    #: is a distraction: it hurts nothing and makes the guards look.
    noise_on_expire: float = 0.0
    noise_kind: str = "stone"


class Projectile(Sprite):
    """Pooled flying hitbox. Recycled through ``ObjectPool``, never rebuilt."""

    def __init__(self, id_factory: IdFactory | None = None) -> None:
        super().__init__()
        factory = id_factory if id_factory is not None else shared_id_factory()
        self.id: str = factory.projectile_id()
        self.image = pygame.Surface((8, 8), pygame.SRCALPHA)
        self.rect = self.image.get_rect()
        self.hitbox = pygame.FRect(0, 0, 8, 8)
        self.velocity = Vector2(0, 0)
        self.shooter_id: str | None = None
        self.faction: str = "neutral"
        self.contact_shape: ShapePose = ShapePose(ShapeKind.AABB, (8.0, 8.0))
        self._previous_contact_shape: ShapePose | None = None
        self._previous_contact_rect: pygame.FRect | None = None
        self.config: ProjectileConfig = ProjectileConfig()
        self.life: float = 0.0
        self.active: bool = False
        self.is_dead: bool = True
        self.targets_hit: set[str] = set()
        self.facing_right: bool = True
        from src.simulation.combat.combat_component import NullCombatComponent

        self.combat = NullCombatComponent()

    @property
    def hurtbox(self) -> pygame.FRect:
        """Body box used if something intercepts the projectile itself."""
        return self.hitbox

    #: A projectile's hit kills what it would kill: it leaves no one doomed.
    finish = Finish.NONE

    def on_hit_confirmed(
        self, target: Combatant, combo_advanced: bool, result: DamageResult
    ) -> None:
        """A projectile is owed nothing for a hit."""
        del target, combo_advanced, result

    def launch(
        self,
        config: ProjectileConfig,
        pos: tuple[float, float] | Vector2,
        velocity: tuple[float, float] | Vector2,
        faction: str,
        *,
        shooter_id: str | None = None,
    ) -> None:
        """Arm a pooled instance for flight."""
        self.config = config
        self.hitbox = pygame.FRect(pos[0], pos[1], config.size[0], config.size[1])
        self.contact_shape = ShapePose(
            config.shape,
            config.size,
            (self.hitbox.centerx, self.hitbox.centery),
            config.angle,
        )
        self._previous_contact_shape = None
        self._previous_contact_rect = None
        self.velocity = Vector2(velocity)
        self.faction = faction
        self.shooter_id = shooter_id
        self.facing_right = self.velocity.x >= 0
        self.life = config.lifetime
        self.active = True
        self.is_dead = False
        self.targets_hit.clear()
        self.image = self._surface_for(config.size)
        self.rect = pygame.Rect(int(pos[0]), int(pos[1]), int(config.size[0]), int(config.size[1]))
        self.sync_rects()

    def _surface_for(self, size: tuple[float, float]) -> pygame.Surface:
        """The flight surface for ``size``, rebuilt only when the size changes.

        This instance comes from an :class:`~src.simulation.object_pool.ObjectPool`,
        and the pool's whole premise is that a recycled projectile costs an
        arming rather than a construction. Allocating a surface here gave
        that back on every launch: a pooled object whose largest field was
        still rebuilt from scratch each time.

        Reuse is keyed on the size, because a surface is blitted into a
        rectangle of the projectile's size and ``pygame.blit`` silently
        resamples a source that does not fit — so a projectile resized onto a
        borrowed surface would be drawn at the wrong scale.
        """
        wanted = (max(1, int(size[0])), max(1, int(size[1])))
        surface = self.image
        if surface is None or surface.get_size() != wanted:
            surface = pygame.Surface(wanted, pygame.SRCALPHA)
        # Blank: the strike layer draws the shot, glow and trail included.
        surface.fill((0, 0, 0, 0))
        return surface

    def reset(self) -> None:
        """Park the instance back to an inert state (pool ``reset`` hook)."""
        self.active = False
        self.is_dead = True
        self.life = 0.0
        self.velocity.update(0, 0)
        self.targets_hit.clear()
        self._previous_contact_shape = None
        self._previous_contact_rect = None
        self.faction = "neutral"
        self.shooter_id = None
        self.facing_right = True
        self.hitbox = pygame.FRect(0, 0, 8, 8)
        self.contact_shape = ShapePose(ShapeKind.AABB, (8.0, 8.0))
        self.config = ProjectileConfig()
        from src.simulation.combat.combat_component import NullCombatComponent

        self.combat = NullCombatComponent()

    def sync_rects(self) -> None:
        """Keep the integer ``rect`` (render/cull) on the float ``hitbox``."""
        assert self.rect is not None
        self.rect.topleft = (int(self.hitbox.x), int(self.hitbox.y))

    def capture_contact_origin(self) -> None:
        self._previous_contact_shape = self.contact_shape
        self._previous_contact_rect = self.hitbox.copy()

    def swept_contact_rect(self) -> pygame.FRect:
        """Return the projectile AABB swept over the current tick."""
        return swept_box(self._previous_contact_rect, self.hitbox)

    def swept_contact_shapes(self) -> tuple[SweptShape, ...]:
        return (SweptShape(self._previous_contact_shape, self.contact_shape),)

    def update(self, delta_time: float) -> None:
        """Integrate flight and age; expire without freeing (system frees)."""
        if not self.active or self.is_dead:
            return
        self.velocity.y += self.config.gravity * delta_time
        self.hitbox.x += self.velocity.x * delta_time
        self.hitbox.y += self.velocity.y * delta_time
        self.contact_shape = ShapePose(
            self.contact_shape.kind,
            self.contact_shape.size,
            (self.hitbox.centerx, self.hitbox.centery),
            self.contact_shape.angle,
        )
        self.life -= delta_time
        if self.life <= 0.0:
            self.is_dead = True
            self.active = False
        self.sync_rects()

    def can_contact(self, target_id: str) -> bool:
        """One shared contact per target (no double damage, even on pierce)."""
        return target_id not in self.targets_hit

    def save_state(self) -> dict[str, object]:
        """Minimal snapshot for tests/debug (not part of rollback yet)."""
        return {
            "id": self.id,
            "pos": (self.hitbox.x, self.hitbox.y),
            "velocity": (self.velocity.x, self.velocity.y),
            "life": self.life,
            "active": self.active,
        }


#: Straight firebolt for debug key V.
FIREBOLT_CONFIG = ProjectileConfig(
    size=(12.0, 12.0),
    lifetime=2.0,
    hit=HitProperties(
        damage=10,
        knockback=KnockbackConfig(power=(250.0, -100.0)),
        damage_type=DamageType.PIERCE,
        stagger=0.15,
    ),
    pierce=False,
)

#: Distraction stone for debug key N: no damage, a noise where it lands.
STONE_CONFIG = ProjectileConfig(
    size=(8.0, 8.0),
    lifetime=0.9,
    gravity=900.0,
    hit=HitProperties(damage=0.0),
    look="stone",
    noise_on_expire=1.0,
    noise_kind="stone",
)

#: Piercing bolt for debug key B.
PIERCING_BOLT_CONFIG = ProjectileConfig(
    size=(14.0, 14.0),
    lifetime=2.5,
    hit=HitProperties(
        damage=8,
        knockback=KnockbackConfig(power=(200.0, -80.0)),
        damage_type=DamageType.PIERCE,
        stagger=0.1,
    ),
    pierce=True,
)
