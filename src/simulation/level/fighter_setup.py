from __future__ import annotations

from typing import TYPE_CHECKING

from src.shared.contracts import AssetPort
from src.simulation.combat.combat_component import CombatComponent
from src.simulation.entities.enemies.enemy import Enemy
from src.simulation.entities.enemies.factory import create_enemy
from src.simulation.entities.enemies.schema import EnemyConfig
from src.simulation.entities.entity import Entity
from src.simulation.entities.id_factory import IdFactory
from src.simulation.entities.player import Player
from src.simulation.physics.spatial_hash import SpatialHash
from src.simulation.settings import Tuning
from src.simulation.sprite_groups import SpriteGroups

if TYPE_CHECKING:
    from src.simulation.level.level import Level


def add_enemy(
    name: str,
    pos: tuple[float, float],
    groups: SpriteGroups,
    player: Player | None,
    *,
    config: EnemyConfig | None,
    spatial_hash: SpatialHash | None,
    id_factory: IdFactory,
    reverse: bool | None = None,
    tuning: Tuning | None = None,
    asset_port: AssetPort | None = None,
) -> Enemy:
    enemy = create_enemy(
        name,
        pos,
        (groups.all_sprites,),
        groups.collision_sprites,
        player,
        config=config,
        spatial_hash=spatial_hash,
        id_factory=id_factory,
        reverse=reverse,
        tuning=tuning,
        asset_port=asset_port,
    )
    groups.add_fighter(enemy)
    return enemy


def wire_fighter(level: Level, fighter: Entity) -> None:
    """Give one fighter the level's shared perception and AI collaborators."""
    if isinstance(fighter.combat, CombatComponent):
        fighter.combat.noise_sink = level.perception_system.noise_queue
    if isinstance(fighter, Enemy):
        fighter.belief_map = level.perception_system.belief_map
        fighter.alert_board = level.perception_system.alert_board
        fighter.attack_director = level.combat_director
        fighter.role_coordinator = level.role_coordinator
        fighter.platform_graph = level.platform_graph
        fighter.death_border_bottom = level.level_data.config.death_border_bottom
        fighter.hazard_sprites = level.groups.hazard_sprites
        fighter.hide_zones = level.hide_zones
        fighter.summon_reserve = level._release_reserve
        fighter.exit_points = tuple(
            (rect.centerx, rect.centery)
            for sprite in level.groups.exit_sprites
            if (rect := sprite.rect) is not None
        )
