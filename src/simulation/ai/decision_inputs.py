from __future__ import annotations

from typing import TYPE_CHECKING

from src.simulation.combat.frame_data import Height, PhaseState
from src.simulation.settings import AI

if TYPE_CHECKING:
    from src.simulation.entities.enemies.enemy import Enemy


def decision_inputs(enemy: Enemy, allies: int, ally_engaged: bool) -> dict[str, float]:
    """Everything the decision layer is allowed to weigh, normalised."""
    player = enemy.player
    distance = abs(player.hitbox.centerx - enemy.hitbox.centerx) if player is not None else 1e9
    reach = enemy.vision_range if enemy.vision_range > 0.0 else 1.0
    in_reach = 1.0 if enemy.is_player_in_range(enemy.attack_range) else 0.0
    health = enemy.health / enemy.max_health if enemy.max_health > 0.0 else 1.0
    swinging = player is not None and player.combat.is_attacking
    recovery = (
        1.0
        if swinging and player is not None and player.combat.state.sub_state is PhaseState.RECOVERY
        else 0.0
    )
    # A recovering swing is no longer a threat: it is an invitation.
    attacking = 0.0 if recovery else (1.0 if swinging else 0.0)
    ally = enemy.nearest_ally()
    ally_far = (
        1.0
        if ally is None
        else max(
            0.0,
            1.0 - min(1.0, abs(ally.hitbox.centerx - enemy.hitbox.centerx) / AI.REGROUP_RADIUS_PX),
        )
    )
    facing_away = 0.0
    if player is not None:
        away = (player.facing_right and player.hitbox.centerx < enemy.hitbox.centerx) or (
            not player.facing_right and player.hitbox.centerx > enemy.hitbox.centerx
        )
        facing_away = 1.0 if away else 0.0
    busy_with_ally = 1.0 if swinging and ally_engaged else 0.0
    inputs = {
        "visible": 1.0 if enemy.perception.visible else 0.0,
        "player_attacking": attacking,
        "player_recovery": recovery,
        "player_facing_away": facing_away,
        "ally_far": ally_far,
        "in_reach": in_reach,
        "not_in_reach": 1.0 - in_reach,
        "closeness": max(0.0, 1.0 - min(1.0, distance / reach)),
        "ally_pressure": min(1.0, allies / max(1, AI.MAX_ATTACKERS)),
        "health": max(0.0, min(1.0, health)),
        "danger": 1.0 - max(0.0, min(1.0, health)),
        "pressure": enemy.pressure,
        "player_busy_with_ally": busy_with_ally,
        "incoming_low": 1.0
        if (incoming := enemy._incoming_phase()) is not None and incoming.hit.height is Height.LOW
        else 0.0,
    }
    # The type's own bias: a rusher underweights the player's swing, a
    # skirmisher overweights it. Unknown keys are ignored, not an error,
    # so a weight can be left in the data after an input is renamed.
    for key, weight in enemy.think_weights.items():
        if key in inputs:
            inputs[key] = max(0.0, min(1.0, inputs[key] * weight))
    return inputs
