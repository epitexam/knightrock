from __future__ import annotations

import math
from typing import TYPE_CHECKING

import pygame

from src.simulation.physics.platform_graph import RouteStep
from src.simulation.physics.spatial_hash import collider_box
from src.simulation.settings import AI

if TYPE_CHECKING:
    from src.simulation.entities.enemies.enemy import Enemy


def landing_is_safe(enemy: Enemy, x: float, landing_y: float | None = None) -> bool:
    """Whether the move at ``x`` avoids a hazard on the way to its landing.

    A chute onto spikes is not a route, it is a death. With a landing height
    the band is exactly the travel; without one it is the whole drop reach.
    The hazard bodies are wired in by the level; an empty set means
    "nothing known to avoid".
    """
    feet = enemy.hitbox.bottom
    if landing_y is None:
        top, bottom = feet, feet + AI.MAX_LEDGE_DROP_PX
    else:
        # A margin past the landing: a floor spike whose top is exactly the
        # landing surface would otherwise be touched only edge to edge.
        top, bottom = min(feet, landing_y), max(feet, landing_y) + 8.0
    probe = pygame.FRect(x - 10.0, top, 20.0, max(1.0, bottom - top))
    for hazard in enemy.hazard_sprites:
        box = collider_box(hazard)
        if box is not None and probe.colliderect(box):
            return False
    return True


def route_to_player(enemy: Enemy) -> tuple[RouteStep, ...] | None:
    """The platform graph's route from here to the player, if any.

    No graph -- a stub, a bare arena -- means "unknown", answered as no
    route so the old wait-and-turn behaviour is unchanged.
    """
    graph = enemy.platform_graph
    player = enemy.player
    if graph is None or player is None:
        return None
    return graph.route(
        (enemy.hitbox.centerx, enemy.hitbox.bottom),
        (player.hitbox.centerx, player.hitbox.bottom),
        enemy.jump_range(),
        enemy.jump_apex(),
        AI.MAX_LEDGE_DROP_PX,
    )


def approach_offset(entity: Enemy, player_x: float) -> float:
    desired = entity.tactical_x
    if not math.isfinite(desired):
        desired = player_x + entity.engagement_side * AI.ENGAGEMENT_OFFSET_PX
    elif entity.thought == "flank":
        desired = 2.0 * player_x - desired
    return desired - entity.hitbox.centerx
