from __future__ import annotations

from typing import TYPE_CHECKING

from src.simulation.ai.decision_inputs import SquadView, decision_inputs
from src.simulation.ai.thinker import DEFAULT_DECISIONS, ranked
from src.simulation.combat.frame_data import Height, PhaseState
from src.simulation.settings import AI

if TYPE_CHECKING:
    from src.simulation.entities.enemies.enemy import Enemy


def role_for(archetype: str, action: str) -> str | None:
    if action == "flank":
        return "flank"
    if action == "hold":
        return "blocker"
    if archetype == "artillery" and action == "engage":
        return "ranged"
    return None


def role_available(enemy: Enemy, role: str | None) -> bool:
    if role is None:
        return True
    if enemy.role_coordinator is not None:
        return enemy.role_coordinator.holder(role) in (None, enemy.id)
    return all(
        role_for(ally.role, ally.think_pending or ally.thought) != role for ally in enemy.allies()
    )


def can_execute(enemy: Enemy, action: str, squad: SquadView | None = None) -> bool:
    player = enemy.player
    if player is None or not enemy.perception.visible:
        return False
    if action == "regroup":
        if squad is None:
            ally = enemy.nearest_ally()
            distance = abs(ally.hitbox.centerx - enemy.hitbox.centerx) if ally else None
        else:
            distance = squad.nearest_distance
        return (
            distance is not None
            and distance > AI.CHASE_STOP_DISTANCE_PX
            and enemy.health < enemy.max_health
        )
    if action == "hold":
        return enemy.is_player_in_range(enemy.attack_range)
    if action == "punish":
        return player.combat.is_attacking and player.combat.state.sub_state is PhaseState.RECOVERY
    if action in ("respect", "hop"):
        if not player.combat.is_attacking or player.combat.state.sub_state is PhaseState.RECOVERY:
            return False
        if action == "hop":
            phase = enemy._incoming_phase()
            return (
                enemy.can_jump
                and enemy.jump_height > 0.0
                and enemy.on_surface.get("floor", False)
                and phase is not None
                and phase.hit.height is Height.LOW
            )
        return True
    return action in ("engage", "flank")


def rank_actions(enemy: Enemy, squad: SquadView) -> tuple[tuple[str, float], ...]:
    options = []
    probe = getattr(enemy, "debug_probe", None)
    for decision in DEFAULT_DECISIONS:
        action = decision.action
        if not can_execute(enemy, action, squad):
            if probe is not None:
                probe.options.append(f"{action} · {_requirements(action)}")
        elif not role_available(enemy, role_for(enemy.role, action)):
            if probe is not None:
                probe.options.append(f"{action} · role taken")
        else:
            options.append(decision)
    scores = ranked(decision_inputs(enemy, squad), tuple(options))
    if probe is not None:
        probe.scores = scores
    return scores


def _requirements(action: str) -> str:
    return {
        "regroup": "needs ally, gap and injury",
        "hold": "out of reach",
        "punish": "no recovery",
        "respect": "no active threat",
        "hop": "needs jump + low threat",
    }.get(action, "unavailable")
