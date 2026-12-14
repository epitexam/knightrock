from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, cast

import pygame

from src.simulation.entities.entity import EntitySnapshot
from src.simulation.entities.projectile import Projectile
from src.simulation.rollback import LevelSnapshot, PlatformSnapshot, ProjectileSnapshot

if TYPE_CHECKING:
    from src.simulation.ecs.table import DenseTable
    from src.simulation.level.level import Level
    from src.simulation.sprites import MovingPlatform


def save_state(level: Level) -> LevelSnapshot:
    """Capture the whole level's simulation state for rollback.

    Groups the per-entity snapshots (keyed by deterministic ``entity_id``)
    with the level's own transient state and the moving-platform
    kinematics.  The entity grid and camera are *derived* state — rebuilt
    from entity positions / player position — so they are not captured.
    """
    entities: dict[str, EntitySnapshot] = {}
    for entity in level.groups.fighters:
        snapshot = entity.save_state()
        key = snapshot.entity_id
        suffix = 1
        while key in entities:
            key = f"{snapshot.entity_id}:{suffix}"
            suffix += 1
        entities[key] = snapshot

    platforms = [
        PlatformSnapshot(
            platform=platform,
            pos=(platform.pos.x, platform.pos.y),
            current_target=platform.current_target,
            direction=platform.direction,
        )
        for platform in level.groups.moving_platforms
    ]

    projectiles = [
        ProjectileSnapshot(
            projectile=shot,
            id=shot.id,
            pos=(shot.hitbox.x, shot.hitbox.y),
            velocity=(shot.velocity.x, shot.velocity.y),
            life=shot.life,
            active=shot.active,
            is_dead=shot.is_dead,
            faction=shot.faction,
            shooter_id=shot.shooter_id,
            facing_right=shot.facing_right,
            config=shot.config,
            contact_shape=replace(shot.contact_shape),
            targets_hit=frozenset(shot.targets_hit),
            handle=level.projectile_system.handle_for(shot),
        )
        for shot in level.groups.projectile_sprites
        if isinstance(shot, Projectile)
    ]

    input_current, input_previous = level.input_manager.snapshot()
    return LevelSnapshot(
        tick=level.tick,
        resume_after_tick=level.resume_after_tick,
        hit_stop_timer=level.gameplay_loop.combat_system.hit_stop_timer,
        respawn_timer=level.respawn_timer,
        deaths=level.deaths,
        exit_reached=level.exit_reached,
        player_dead_emitted=level.notification_system.player_dead_emitted,
        completed_emitted=level.notification_system.completed_emitted,
        input_current=input_current,
        input_previous=input_previous,
        entities=entities,
        platforms=platforms,
        projectiles=projectiles,
        parked=level.projectile_system.parked_state(),
        parts={name: provider.save_state() for name, provider in level.snapshot_providers.items()},
    )


def _restore_snapshot_parts(level: Level, snapshot: LevelSnapshot) -> None:
    """Restore state contributed by registered subsystems."""
    for name, provider in level.snapshot_providers.items():
        if name in snapshot.parts:
            provider.load_state(snapshot.parts[name])


def _restore_entity(level: Level, entity_snapshot: EntitySnapshot) -> None:
    """Re-register one fighter, then teleport its state back."""
    entity = entity_snapshot.entity
    if entity not in level.groups.fighters:
        level.groups.fighters.append(entity)
        if entity.presentation is not None:
            entity.presentation.add(*entity_snapshot.groups)
    entity.bind_movement(level.movement_table)
    entity.bind_vitals(level.vitals_table)
    entity.bind_geometry(level.geometry_table)
    entity.bind_combat(level.combat_table)
    entity.ensure_presentation(level.groups)
    entity.load_state(entity_snapshot)


def _order_rows(table: DenseTable, ranks: dict[int, int]) -> None:
    owners = table.column("owner")
    table.alive.sort(key=lambda slot: ranks[id(owners[slot])])


def _order_proxies[T: pygame.sprite.Sprite](
    group: pygame.sprite.Group[T], ranks: dict[int, int]
) -> None:
    sprites = group.sprites()
    proxies = [sprite for sprite in sprites if id(sprite) in ranks]
    ordered = sorted(proxies, key=lambda sprite: ranks[id(sprite)])
    if ordered == proxies:
        return
    replacements = iter(ordered)
    group.empty()
    group.add(*(next(replacements) if id(sprite) in ranks else sprite for sprite in sprites))


def _restore_fighter_order(level: Level, snapshot: LevelSnapshot) -> None:
    groups = level.groups
    fighters = [state.entity for state in snapshot.entities.values()]
    if groups.fighters == fighters:
        return
    groups.fighters[:] = fighters
    ranks = {id(fighter): i for i, fighter in enumerate(fighters)}
    for table in (level.movement_table, level.geometry_table, level.combat_table):
        _order_rows(table, ranks)
    _order_rows(level.vitals_table, {id(f.vitals): i for i, f in enumerate(fighters)})
    proxies = {id(f.presentation): i for i, f in enumerate(fighters)}
    for group in (groups.entity_sprites, groups.combat_sprites, groups.all_sprites):
        _order_proxies(group, proxies)
    _order_proxies(groups.presentation_sprites, proxies)


def load_state(level: Level, snapshot: LevelSnapshot) -> None:
    """Rewind the level to a captured tick.

    Repairs the live sprite groups as it restores: entities absent from
    the snapshot (spawned later) are reaped, and entities killed since
    capture are re-added to their recorded groups before their state is
    loaded.  The entity grid is left untouched — it is rebuilt from
    entity positions at the start of the next tick.
    """
    _restore_snapshot_parts(level, snapshot)
    level.tick = snapshot.tick
    level.resume_after_tick = snapshot.resume_after_tick
    level.gameplay_loop.combat_system.hit_stop_timer = snapshot.hit_stop_timer
    level.respawn_timer = snapshot.respawn_timer
    level.deaths = snapshot.deaths
    level.exit_reached = snapshot.exit_reached
    level.notification_system.player_dead_emitted = snapshot.player_dead_emitted
    level.notification_system.completed_emitted = snapshot.completed_emitted
    level.input_manager.restore_snapshot(snapshot.input_current, snapshot.input_previous)

    # Reap entities that did not exist at capture time (e.g. a debug
    # spawn after the target tick) — they must not pollute the restored
    # simulation.
    captured = {state.entity for state in snapshot.entities.values()}
    for entity in list(level.groups.fighters):
        if entity not in captured:
            entity.kill()

    for entity_snapshot in snapshot.entities.values():
        _restore_entity(level, entity_snapshot)
    _restore_fighter_order(level, snapshot)

    for platform_snapshot in snapshot.platforms:
        platform = cast("MovingPlatform", platform_snapshot.platform)
        platform.pos.x, platform.pos.y = platform_snapshot.pos
        platform.current_target = platform_snapshot.current_target
        platform.direction = platform_snapshot.direction
        platform.rect.topleft = platform.pos
        platform.hitbox.topleft = platform.pos
        platform.old_rect = platform.rect.copy()
        platform.old_hitbox = platform.hitbox.copy()

    _restore_projectiles(level, snapshot)


def _restore_projectiles(level: Level, snapshot: LevelSnapshot) -> None:
    # Projectiles live in their own pooled group. A shot launched after the
    # captured tick belongs to the discarded future and is reaped; a shot
    # that was in flight at capture but has since landed is put back and
    # restored to its captured state.
    captured_handles = {
        id(shot_snapshot.projectile): shot_snapshot.handle for shot_snapshot in snapshot.projectiles
    }
    ordered = [state.projectile for state in snapshot.projectiles]
    if list(level.groups.projectile_sprites) != ordered:
        for shot in list(level.groups.projectile_sprites):
            shot.kill()
        level.groups.projectile_sprites.add(*ordered)
        level.groups.all_sprites.add(*ordered)
    for shot_snapshot in snapshot.projectiles:
        shot = shot_snapshot.projectile
        shot.launch(
            shot_snapshot.config,
            shot_snapshot.pos,
            shot_snapshot.velocity,
            shot_snapshot.faction,
            shooter_id=shot_snapshot.shooter_id,
        )
        shot.life = shot_snapshot.life
        shot.active = shot_snapshot.active
        shot.is_dead = shot_snapshot.is_dead
        shot.facing_right = shot_snapshot.facing_right
        shot.contact_shape = replace(shot_snapshot.contact_shape)
        shot.targets_hit.update(shot_snapshot.targets_hit)
    level.projectile_system.rebuild_table_from_groups(captured_handles)
    level.projectile_system.restore_parked(snapshot.parked)
