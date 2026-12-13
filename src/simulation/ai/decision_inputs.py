from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from src.shared.state_names import StateName
from src.simulation.combat.frame_data import Height, PhaseState
from src.simulation.settings import AI

if TYPE_CHECKING:
    from src.simulation.entities.enemies.enemy import Enemy


_ENGAGED = (StateName.CHASE, StateName.ATTACK, StateName.CHARGE)


@dataclass(frozen=True, slots=True)
class SquadView:
    destinations: tuple[float, ...]
    nearest_distance: float | None


def observe_squad(x: float, allies: Iterable[Enemy]) -> SquadView:
    destinations = []
    nearest = None
    for other in allies:
        ally_x = other.hitbox.centerx
        distance = abs(ally_x - x)
        if nearest is None or distance < nearest:
            nearest = distance
        if other.state_machine.current_state_name in _ENGAGED:
            destination = other.tactical_x
            destinations.append(destination if math.isfinite(destination) else ally_x)
    return SquadView(tuple(destinations), nearest)


def decision_inputs(enemy: Enemy, squad: SquadView) -> dict[str, float]:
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
    ally_far = min(1.0, (squad.nearest_distance or 0.0) / AI.REGROUP_RADIUS_PX)
    facing_away = 0.0
    if player is not None:
        offset = enemy.hitbox.centerx - player.hitbox.centerx
        facing_away = float(offset < 0.0 if player.facing_right else offset > 0.0)
    busy_with_ally = 1.0 if swinging and squad.destinations else 0.0
    inputs = {
        "visible": 1.0 if enemy.perception.visible else 0.0,
        "player_attacking": attacking,
        "player_recovery": recovery,
        "player_facing_away": facing_away,
        "ally_far": ally_far,
        "in_reach": in_reach,
        "not_in_reach": 1.0 - in_reach,
        "closeness": max(0.0, 1.0 - min(1.0, distance / reach)),
        "ally_pressure": min(1.0, len(squad.destinations) / max(1, AI.MAX_ATTACKERS)),
        "health": max(0.0, min(1.0, health)),
        "danger": 1.0 - max(0.0, min(1.0, health)),
        "pressure": enemy.pressure,
        "player_busy_with_ally": busy_with_ally,
        "incoming_low": 1.0
        if attacking
        and (incoming := enemy._incoming_phase()) is not None
        and incoming.hit.height is Height.LOW
        else 0.0,
    }
    # The type's own bias: a rusher underweights the player's swing, a
    # skirmisher overweights it. Unknown keys are ignored, not an error,
    # so a weight can be left in the data after an input is renamed.
    for key, weight in enemy.think_weights.items():
        if key in inputs:
            inputs[key] = max(0.0, min(1.0, inputs[key] * weight))
    return inputs
