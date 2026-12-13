"""Building an enemy from its configuration."""

from collections.abc import Sequence
from dataclasses import replace

import pygame
from pygame.math import Vector2
from pygame.sprite import Group

from src.shared.contracts import AssetPort
from src.simulation.entities.enemies.enemy import Enemy, PlayerReference
from src.simulation.entities.enemies.schema import EnemyConfig
from src.simulation.entities.id_factory import IdFactory
from src.simulation.physics.spatial_hash import SpatialHash
from src.simulation.settings import Tuning


def create_enemy(
    name: str,
    pos: Sequence[float] | Vector2,
    groups: Group[pygame.sprite.Sprite] | Sequence[Group[pygame.sprite.Sprite]],
    collision_sprites: Group[pygame.sprite.Sprite],
    player_reference: PlayerReference | None = None,
    config: EnemyConfig | None = None,
    spatial_hash: SpatialHash | None = None,
    reverse: bool | None = None,
    id_factory: IdFactory | None = None,
    tuning: Tuning | None = None,
    asset_port: AssetPort | None = None,
) -> Enemy:
    """Create the enemy called ``name``.

    Parameters
    ----------
    name : str
        The enemy type (``"goblin"``, ``"dummy"``...), shown in the debug card.
    pos : Sequence[float] | Vector2
        Starting top-left position, normalized to a tuple of floats.
    groups : Group | Sequence[Group]
        Sprite group(s) to add this enemy to.
    collision_sprites : Group
        Group of sprites that block movement.
    player_reference : PlayerReference | None
        Reference to the player entity for AI targeting.
    config : EnemyConfig | None
        The configuration to build from. A level passes the one from the
        bundle it was given; without one, the shipped ``enemies.json`` entry
        for ``name`` is used -- never a copy kept in code (audit C4).
    spatial_hash : SpatialHash | None
        Shared collision grid covering ``collision_sprites``, so a
        runtime-spawned enemy is wired for O(1) neighbour lookups at birth.
    reverse : bool | None
        Authored patrol direction; ``None`` keeps the coin toss.

    Raises
    ------
    KeyError
        If no ``config`` is given and ``enemies.json`` has no ``name``.
    """
    if config is None:
        # Local: the data layer imports the enemy schema from this package.
        from src.simulation.data.provider import shipped_gameplay_data

        config = shipped_gameplay_data().enemies[name]
    if reverse is not None:
        config = replace(config, reverse=reverse)
    return Enemy(
        pos=(float(pos[0]), float(pos[1])),
        groups=groups,
        collision_sprites=collision_sprites,
        player_reference=player_reference,
        config=config,
        enemy_type=name,
        spatial_hash=spatial_hash,
        id_factory=id_factory,
        tuning=tuning,
        asset_port=asset_port,
    )
