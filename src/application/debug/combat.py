"""Observations of the exact inputs, geometry and resolutions of one fixed step."""

from dataclasses import replace

from src.shared.debug_records import Point, TickProbe, TickRecord
from src.simulation.entities.entity import Entity
from src.simulation.level.level import Level


def input_rows(level: Level, stop: bool, probe: TickProbe) -> list[str]:
    held, previous = level.input_manager.snapshot()
    buffer = level.player.input_handler
    actions = " ".join(sorted(a.value for a in held.held_actions))
    if not stop:
        for action in sorted(held.held_actions - previous.held_actions, key=lambda a: a.value):
            probe.events.append("Consumed " + action.value)
    return [
        "# Player input",
        "Poll suspended" if stop else f"Axis {held.move_axis:+.2f}   {actions or '-'}",
        f"Buffer   {buffer.buffered_action or '-'}   {buffer.buffer_timer:.2f}s",
        *probe.inputs,
    ]


def moves(actor: Entity) -> tuple[str, list[str]]:
    combat = actor.combat
    state = combat.state
    attack = getattr(state, "attack_name", None) or ""
    phase = getattr(state, "sub_state", None)
    rows = [
        f"# {attack or 'idle'}   {actor.stance.value}",
        f"Phase {getattr(state, 'phase_index', 0)}   {getattr(phase, 'value', '-')}   f{getattr(state, 'frame_counter', 0)}",
    ]
    rows.extend(f"CD {name}   {time:.2f}s" for name, time in combat.cooldowns.items() if time > 0)
    return attack, rows[:10]


def combat_record(
    r: TickRecord, actor: Entity, level: Level, probe: TickProbe, before: Point, health: float
) -> TickRecord:
    attack, rows = moves(actor)
    rows.extend(input_rows(level, r.hit_stop, probe))
    if probe.missed:
        rows.append(f"! {probe.missed} extra pairs")
    for pair in probe.pairs:
        if pair.outcome == "hit":
            probe.events.append("Hit")
        elif pair.outcome in ("guard", "evaded"):
            probe.events.append(pair.outcome)
        elif pair.outcome not in ("no overlap", "no vulnerable overlap"):
            probe.events.append("Refusal")
    shots = tuple(
        (f"{key}.{generation}", s.hitbox.center)
        for s in list(level.groups.projectile_sprites)[:12]
        for key, generation in (level.projectile_system.handle_for(s),)
    )
    physics = [
        f"Feet in   {before[0]:.1f}, {before[1]:.1f}",
        f"Feet out  {r.position[0]:.1f}, {r.position[1]:.1f}",
        f"HP {health:g} > {actor.health:g}",
        f"Velocity {actor.velocity.x:.1f}, {actor.velocity.y:.1f}",
        *probe.physics,
        "# Projectiles",
    ]
    physics.extend(f"{key}   {pt[0]:.1f}, {pt[1]:.1f}" for key, pt in shots)
    return replace(
        r,
        attack=attack,
        combat=tuple(rows),
        physics=tuple(physics),
        pairs=tuple(probe.pairs),
        shots=shots,
        events=tuple(dict.fromkeys(probe.events)),
    )
