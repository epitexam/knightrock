from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, cast

import pygame

from src.simulation.ecs.presentation import PresentationSprite

if TYPE_CHECKING:
    from src.simulation.ecs.combat_table import CombatTable
    from src.simulation.ecs.geometry_table import GeometryTable
    from src.simulation.ecs.movement_table import MovementTable
    from src.simulation.ecs.vitals_table import VitalsTable
    from src.simulation.entities.entity import Entity
    from src.simulation.entities.projectile import Projectile
    from src.simulation.sprites import MovingPlatform


class _RegisteringGroup(pygame.sprite.Group[pygame.sprite.Sprite]):
    """A proxy group that also files fighters through the one registration seam."""

    def __init__(self, owner: SpriteGroups) -> None:
        # Group.__init__ calls add() on an empty list; the guard must exist
        # before super() runs.
        self._owner = owner
        self._registering = True
        super().__init__()
        self._registering = False

    def add(self, *sprites: pygame.sprite.Sprite) -> None:  # type: ignore[override]  # pygame's stub takes Any
        super().add(*sprites)
        if self._registering:
            return
        for sprite in sprites:
            fighter = getattr(sprite, "entity", None)
            if fighter is None and hasattr(sprite, "bind_movement"):
                fighter = sprite  # an Entity added directly, not through a proxy
            if fighter is None or fighter in self._owner.fighters:
                continue
            self._owner.add_fighter(fighter)


@dataclass
class SpriteGroups:
    """The world's sprite planes, split by how the renderer has to treat them.

    Three planes matter to a frame, and they differ in one property: whether
    the sprite moves.

    - ``static_sprites`` and ``fg_sprites`` hold the tile layers. They are
      built once when the level loads and never move, so the renderer culls
      them through a spatial index
      (:class:`~src.presentation.rendering.tile_chunk_index.TileChunkIndex`) instead
      of testing every tile against the camera sixty times a second. ``fg``
      is separate from the rest because it draws *last*, on top of
      everything else.
    - ``all_sprites`` holds everything that moves: the player, enemies,
      hazards, moving platforms, projectiles, the exit. Tens of sprites, so
      scanning it is cheap and stays exact.

    The tile layers are therefore **not** in ``all_sprites``. That is what
    makes the indexed cull pay off: leaving them there would force the
    renderer to walk all ~970 of them every frame just to discover it had
    already drawn them through the index. Anything that wants the whole world
    -- the debug overlay, the sprite counter -- chains the planes instead of
    reading one group, and ``tests/unit/test_tile_chunk_index.py`` asserts the
    partition is total so a sprite cannot go missing from a frame.
    """

    # Homogeneous planes say what they hold, so a consumer gets the real type.
    all_sprites: pygame.sprite.Group[pygame.sprite.Sprite] = field(
        default_factory=pygame.sprite.Group
    )
    # Tiles and platforms mixed: the physics protocols narrow each use.
    collision_sprites: pygame.sprite.Group[pygame.sprite.Sprite] = field(
        default_factory=pygame.sprite.Group
    )
    moving_platforms: pygame.sprite.Group[MovingPlatform] = field(
        default_factory=pygame.sprite.Group
    )
    # FX sprites carry their own flags (behind, image) beyond pygame's base.
    fx_sprites: pygame.sprite.Group[pygame.sprite.Sprite] = field(
        default_factory=pygame.sprite.Group
    )
    projectile_sprites: pygame.sprite.Group[Projectile] = field(default_factory=pygame.sprite.Group)
    fg_sprites: pygame.sprite.Group[pygame.sprite.Sprite] = field(
        default_factory=pygame.sprite.Group
    )
    exit_sprites: pygame.sprite.Group[pygame.sprite.Sprite] = field(
        default_factory=pygame.sprite.Group
    )
    # Heterogeneous by nature: proxies, entities and stand-ins mixed. Each
    # consumer narrows to the protocol it needs, so the element type is Any --
    # written, not bare, which is what this phase asks for.
    combat_sprites: pygame.sprite.Group[pygame.sprite.Sprite] = field(
        default_factory=pygame.sprite.Group
    )
    entity_sprites: pygame.sprite.Group[pygame.sprite.Sprite] = field(
        default_factory=pygame.sprite.Group
    )
    """The fighters' draw proxies -- the player and the enemies -- and nothing
    else. Simulation code reads ``fighters`` or the dense tables instead."""
    hazard_sprites: pygame.sprite.Group[pygame.sprite.Sprite] = field(
        default_factory=pygame.sprite.Group
    )

    #: Set by the level before the world is built; fighters filed through
    #: ``add_fighter`` then get their kinematic row in one place.
    movement_table: MovementTable | None = None
    vitals_table: VitalsTable | None = None
    geometry_table: GeometryTable | None = None
    combat_table: CombatTable | None = None
    presentation_sprites: pygame.sprite.Group[PresentationSprite] = field(
        default_factory=pygame.sprite.Group
    )
    #: Plain roster of simulation objects, for identity comparisons and
    #: snapshots: pygame groups now hold only draw proxies.
    fighters: list[Entity] = field(default_factory=list)

    def __post_init__(self) -> None:
        """Make direct additions to the proxy group file the fighter as well.

        Test fixtures and old debug paths used to add a fighter proxy straight
        to ``entity_sprites``, leaving the dense tables without a row and
        forcing ``GameplayLoop`` to union two rosters. Routing those additions
        through :meth:`add_fighter` makes the table the roster for real
        fighters while still accepting plain stand-in sprites.
        """
        self.entity_sprites = _RegisteringGroup(self)

    static_sprites: pygame.sprite.Group[pygame.sprite.Sprite] = field(
        default_factory=pygame.sprite.Group
    )
    """The frozen tile layers that draw *under* the world (``Terrain``,
    ``BG``, ``Platforms``), in Tiled layer order. Excluded from
    ``all_sprites``; see the class docstring."""

    def add_fighter(self, fighter: Entity) -> None:
        """File a fighter where the world looks for one: drawn, moved, fought.

        The one spelling of it: the world builder and both debug spawns used to
        list the three groups each, and a fourth caller that forgot one would
        build an enemy that is drawn but never hit, or hit but never moved.
        """
        # The proxy group now forwards direct additions here; suppress that
        # forwarding while this method files the proxy itself.
        group = cast("_RegisteringGroup", self.entity_sprites)
        registering = group._registering  # noqa: SLF001 - the seam's own guard
        group._registering = True  # noqa: SLF001
        try:
            fighter.sprite_groups = self
            if fighter not in self.fighters:
                self.fighters.append(fighter)
            fighter.ensure_presentation(self)
            proxy = fighter.presentation
            assert proxy is not None
            self.all_sprites.add(proxy)
            self.entity_sprites.add(proxy)
            self.combat_sprites.add(proxy)
            fighter.roster = self.fighters
            if self.movement_table is not None:
                fighter.bind_movement(self.movement_table)
            if self.vitals_table is not None:
                fighter.bind_vitals(self.vitals_table)
            if self.geometry_table is not None:
                fighter.bind_geometry(self.geometry_table)
            if self.combat_table is not None:
                fighter.bind_combat(self.combat_table)
        finally:
            group._registering = registering  # noqa: SLF001

    @property
    def every_sprite(self) -> tuple[pygame.sprite.Sprite, ...]:
        """Every drawable sprite, in the order a frame paints them.

        Only for consumers that genuinely want the whole world -- the debug
        overlay, the sprite counter. The draw path must not use it: it is an
        O(level) walk, which is the thing the tile index exists to avoid.
        """
        if self.presentation_sprites:
            proxy_ids = {id(proxy) for proxy in self.presentation_sprites}
            moving = (
                *self.presentation_sprites,
                *(
                    s
                    for s in self.all_sprites
                    if id(s) not in proxy_ids and not isinstance(s, PresentationSprite)
                ),
            )
        else:
            moving = (*self.all_sprites,)
        return (*self.static_sprites, *moving, *self.fg_sprites)
